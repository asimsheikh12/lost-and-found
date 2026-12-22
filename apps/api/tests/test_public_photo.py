"""The one photo staff may show passengers. Every other photo stays with staff."""

from io import BytesIO

import pytest
from PIL import Image
from sqlalchemy import update

from core.config import get_settings
from core.db.models import FoundItem, FoundItemPhoto, ServiceCounter, TransitOperator
from core.lostfound.categories import CATEGORIES
from core.lostfound.photos import save_photo
from tests import factories
from tests.test_drafts import CONFIRM, draft  # noqa: F401
from tests.test_transfers import act_as

NEVER_SHOWN = {"phone", "laptop", "wallet", "id_document"}


@pytest.fixture
async def bag(db_session, counter_staff, photo_store):
    """A bag on the shelf with two photos, neither shown. Returns its code and the photo ids."""
    counter = await db_session.get(ServiceCounter, counter_staff.service_counter_id)
    item = await factories.add(
        db_session, factories.held_item(counter, counter_staff, category_slug="bag")
    )
    ids = []
    for colour in ("red", "blue"):
        photo = BytesIO()
        Image.new("RGB", (1600, 1200), colour).save(photo, "JPEG")
        key = await save_photo(photo.getvalue())
        row = FoundItemPhoto(found_item_id=item.id, storage_key=key, upload_sha256=colour)
        ids.append(str((await factories.add(db_session, row)).id))
    await db_session.commit()
    return item.reference_code, ids


async def choose(client, ref, photo_id):
    body = {"photo_id": photo_id}
    return (await client.put(f"/found-items/{ref}/public-photo", json=body)).status_code


async def seen(client, ref):
    """What a passenger gets: the page's word on a photo, and the photo itself."""
    photo = await client.get(f"/items/{ref}/photo")
    return (await client.get(f"/items/{ref}")).json().get("has_photo"), photo.status_code


async def test_passengers_see_only_the_photo_staff_choose(client, bag):
    ref, (red, blue) = bag
    assert await seen(client, ref) == (False, 404)

    assert await choose(client, ref, blue) == 204
    assert await seen(client, ref) == (True, 200)
    assert (await client.get(f"/found-items/{ref}")).json()["public_photo_id"] == blue

    client.cookies.clear()
    photo = await client.get(f"/items/{ref}/photo")
    image = Image.open(BytesIO(photo.content))
    assert image.size == (480, 360)
    pixel = image.convert("RGB").getpixel((5, 5))
    assert isinstance(pixel, tuple) and pixel[2] > 200  # the blue one
    assert photo.headers["cache-control"] == "private, max-age=300"
    page = (await client.get(f"/items/{ref}")).text
    assert red not in page and blue not in page
    # Knowing its id doesn't open the full photo, and only staff choose.
    assert (await client.get(f"/found-items/{ref}/photos/{blue}")).status_code == 401
    assert await choose(client, ref, None) == 401


async def test_staff_can_take_the_photo_down(client, bag):
    ref, (red, _) = bag
    await choose(client, ref, red)
    assert await choose(client, ref, None) == 204
    assert await seen(client, ref) == (False, 404)


def test_the_categories_that_never_show_a_photo():
    assert {s for s, c in CATEGORIES.items() if not c.photo_can_be_public} == NEVER_SHOWN


@pytest.mark.parametrize("category", sorted(NEVER_SHOWN))
async def test_some_categories_never_show_a_photo(client, db_session, bag, category):
    ref, (red, _) = bag
    await db_session.execute(update(FoundItem).values(category_slug=category))
    await db_session.commit()
    assert await choose(client, ref, red) == 409
    assert await seen(client, ref) == (False, 404)


async def test_the_photo_must_be_of_this_item(client, db_session, counter_staff, bag):
    _, (red, _) = bag
    counter = await db_session.get(ServiceCounter, counter_staff.service_counter_id)
    other = await factories.add(
        db_session, factories.held_item(counter, counter_staff, category_slug="bag")
    )
    await db_session.commit()
    assert await choose(client, other.reference_code, red) == 409


async def test_a_missing_item_hides_its_photo_and_a_disposed_one_loses_it(
    client, db_session, redis, counter_staff, bag
):
    ref, (red, _) = bag
    await choose(client, ref, red)
    await client.post(f"/found-items/{ref}/mark-missing")
    assert (await client.get(f"/items/{ref}/photo")).status_code == 404
    await client.post(f"/found-items/{ref}/mark-found")
    assert await seen(client, ref) == (True, 200)

    op = await db_session.get(TransitOperator, counter_staff.transit_operator_id)
    boss = await factories.add(db_session, factories.staff(op, "supervisor"))
    await db_session.commit()
    await act_as(client, db_session, redis, boss)
    body = {"reason": "unclaimed", "method": "donation"}
    assert (await client.post(f"/found-items/{ref}/dispose", json=body)).status_code == 204
    assert (await client.get(f"/items/{ref}/photo")).status_code == 404
    assert (await client.get(f"/found-items/{ref}")).json()["public_photo_id"] is None
    assert await choose(client, ref, red) == 409


async def test_confirming_a_draft_can_show_a_photo(client, draft):  # noqa: F811
    [listed] = (await client.get("/found-items/drafts")).json()["drafts"]
    [photo_id] = listed["photo_ids"]
    url = f"/found-items/{draft}/confirm"

    phone = CONFIRM | {"category_slug": "phone", "public_photo_id": photo_id}
    assert (await client.post(url, json=phone)).status_code == 409
    assert (await client.get("/found-items/drafts")).json()["drafts"]  # still a draft

    body = CONFIRM | {"public_photo_id": photo_id}
    assert (await client.post(url, json=body)).status_code == 204
    [found] = (await client.get("/search", params={"q": "wildcraft navy"})).json()
    assert found["has_photo"] is True
    assert await seen(client, draft) == (True, 200)


async def test_photos_have_their_own_limit(client, bag, monkeypatch):
    monkeypatch.setattr(get_settings(), "recovery_search_per_ip_minute", 1)
    ref, _ = bag
    codes = [(await client.get(f"/items/{ref}/photo")).status_code for _ in range(11)]
    assert codes == [404] * 10 + [429]
    assert (await client.get(f"/items/{ref}")).status_code == 200  # none counted as a lookup
