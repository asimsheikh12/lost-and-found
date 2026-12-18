"""Searches that must keep working, with the real embedding model and the 300 demo items. The first
run downloads the model, about 65 MB.

They all passed, none of them narrowly, when they were picked, so a failure here means a change made
search worse. How good search is overall comes from `make searches`, which has all 150 queries.
"""

import json

from sqlalchemy import select

from app.seed import INVENTORY, seed
from core.db.models import FoundItem
from core.llm import get_embeddings
from core.lostfound import search

# Other words than the item's own, so only the meaning can find them.
IN_THE_TOP_5 = (
    "mi powerbank yellow",
    "orange decathlon jacket medium",
    "purple wildhorn purse",
    "aadhar card with a lanyard",
    "cream f gear bag",
    "green iphone",
    "yellow borosil thermos",
    "white tote bag with zip",
    "black lunch box milton",
    "blue itel keypad phone",
    "hero bike key grey",
    "brown jacket large",
    "yellow luggage with wheels",
    "gold payal in small box",
    "safari suitcase blue",
    "white school jersey",
    "driving license in plastic cover",
)
# Meaning alone puts another item first. The exact words put the right one there.
FIRST = ("gold chain", "borosil flask navy", "ambrane power bank maroon")
NOTHING = (
    "guitar in a black case",
    "blue cricket bat",
    "child's bicycle",
    "red high heel shoes",
    "smart watch",
)


async def test_searches_keep_working(client, db_session, monkeypatch):
    monkeypatch.setattr(search, "get_embeddings", get_embeddings)  # `client` puts in a fake
    await seed(db_session)
    items = (await db_session.scalars(select(FoundItem))).all()
    vectors = get_embeddings().embed_documents([i.public_text for i in items])
    for item, vector in zip(items, vectors, strict=True):
        item.public_embedding = vector
    await db_session.commit()

    async def shown(query: str) -> list[str]:
        response = await client.get("/search", params={"q": query})
        return [r["summary"] for r in response.raise_for_status().json()]

    inventory = [json.loads(x) for x in INVENTORY.read_text().splitlines()]
    queries = INVENTORY.with_name("searches.jsonl").read_text().splitlines()
    wanted = {
        case["query"]: inventory[case["inventory_line"] - 1]["public_summary"]
        for case in map(json.loads, queries)
        if case["inventory_line"]
    }
    worse = [q for q in IN_THE_TOP_5 if wanted[q] not in (await shown(q))[:5]]
    worse += [q for q in FIRST if wanted[q] not in (await shown(q))[:1]]
    worse += [q for q in NOTHING if await shown(q)]
    assert worse == []
