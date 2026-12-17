from io import BytesIO

from PIL import Image
from sqlalchemy import func, select

from core.crypto import decrypt
from core.db.models import FoundItem, FoundItemCustodyEvent, FoundItemPhoto

KEY = {"Idempotency-Key": "a" * 32}


def jpeg() -> bytes:
    out = BytesIO()
    Image.new("RGB", (40, 30), "navy").save(out, "JPEG")
    return out.getvalue()


def upload(client, photos=1, headers=KEY, note="two bank cards inside"):
    files = [("photos", (f"p{i}.jpg", jpeg(), "image/jpeg")) for i in range(photos)]
    return client.post("/found-items", files=files, data={"note": note}, headers=headers)


async def test_logging_an_item_saves_it_and_queues_the_description(
    client, db_session, counter_staff, photo_store, queue
):
    response = await upload(client, photos=2)

    assert response.status_code == 201
    code = response.json()["reference_code"]
    item = await db_session.scalar(select(FoundItem).where(FoundItem.reference_code == code))
    assert item.status == "awaiting_description"
    assert item.current_service_counter_id == counter_staff.service_counter_id
    assert decrypt(item.staff_note_encrypted) == "two bank cards inside"
    photos = (await db_session.scalars(select(FoundItemPhoto))).all()
    assert len(photos) == 2 and all((photo_store / p.storage_key).exists() for p in photos)
    event = await db_session.scalar(select(FoundItemCustodyEvent))
    assert (event.event_type, event.recorded_by_staff_id) == ("handed_in", counter_staff.id)
    assert queue.jobs == [("describe_found_item", (str(item.id),), {})]


async def test_a_retry_with_the_same_key_creates_one_item(
    client, db_session, counter_staff, photo_store, queue
):
    first = await upload(client)
    again = await upload(client)

    assert first.json() == again.json()
    assert await db_session.scalar(select(func.count()).select_from(FoundItem)) == 1
    assert len(queue.jobs) == 1
    other = await upload(client, headers={"Idempotency-Key": "b" * 32})
    assert other.json() != first.json()


async def test_a_failed_upload_can_be_retried_with_the_same_key(
    client, db_session, counter_staff, photo_store
):
    bad = await client.post(
        "/found-items", files=[("photos", ("x.jpg", b"not an image", "image/jpeg"))], headers=KEY
    )
    assert bad.status_code == 422
    assert list(photo_store.iterdir()) == []
    assert (await upload(client)).status_code == 201


async def test_upload_limits(client, counter_staff, photo_store):
    assert (await upload(client, photos=4)).status_code == 422
    assert (await upload(client, headers={})).status_code == 422  # the key is required


async def test_only_signed_in_counter_staff_log_items(client, photo_store):
    assert (await upload(client)).status_code == 401


async def test_staff_home_counts_drafts_on_my_counter(
    client, db_session, counter_staff, photo_store
):
    assert (await client.get("/staff/home")).json() == {
        "drafts_to_review": 0,
        "oldest_draft_waiting_minutes": None,
        "claims_to_decide": 0,
        "suggested_matches": 0,
        "transfers_due": 0,
        "transfers_arriving": 0,
    }
    await upload(client)
    home = (await client.get("/staff/home")).json()
    assert home["drafts_to_review"] == 1 and home["oldest_draft_waiting_minutes"] == 0
