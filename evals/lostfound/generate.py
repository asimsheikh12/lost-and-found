"""Synthetic datasets for the lost and found evals (CAPSTONE_ARCHITECTURE.md section 18).

`uv run python evals/lostfound/generate.py` writes datasets/inventory.jsonl: 300 found items
built from the word lists below with a fixed random seed, so every run writes the same file.
`python -m app.seed` loads it. The data is synthetic; eval results must say so.

Each line: counter, days_ago, time (IST), category_slug, colour, brand, public_summary,
found_location, shelf_location, hidden_details [[detail_kind, value], ...].
"""

import json
import random
from pathlib import Path

OUT = Path(__file__).resolve().parent / "datasets" / "inventory.jsonl"

# Busier stations hand in more items.
COUNTERS = {"RCK-1": 6, "KSG-1": 4, "HKS-1": 3, "NDLS-1": 6, "DLI-1": 3}
RAILWAY = {"NDLS-1", "DLI-1"}

METRO_PLACES = [
    "Platform 1 bench",
    "Platform 2, near the lift",
    "inside the train, ladies coach",
    "inside the train, last coach",
    "near Gate 3 escalator",
    "ticket counter queue",
    "security check tray",
    "concourse, near the AFC gates",
    "seat in the first coach",
]
RAIL_PLACES = [
    "Platform 1 waiting room",
    "Platform 5 bench",
    "Coach S4, seat 23",
    "Coach B2, berth 41",
    "General coach, luggage rack",
    "foot overbridge stairs",
    "cloak room counter",
    "enquiry office queue",
    "Coach A1, under the seat",
    "parcel office entrance",
]

COLOURS = ["black", "blue", "navy blue", "dark blue", "grey", "red", "maroon", "brown", "green",
           "white", "pink", "purple", "yellow", "silver", "beige", "orange"]  # fmt: skip
COLOURS_FOR = {"jewellery": ["gold", "silver"], "id_document": ["white", "blue", "green"]}

# category: (weight, [(thing, [brands; None means no brand]), ...], public features)
CATEGORIES = {
    "bag": (20, [("backpack", ["Wildcraft", "Skybags", "American Tourister", "F Gear", None]),
                 ("handbag", ["Baggit", "Caprese", "Lavie", None]),
                 ("laptop bag", ["HP", "Dell", "Targus", None]),
                 ("cloth shopping bag", [None]), ("trolley bag", ["Safari", "VIP", None])],
            ["with a front zip pocket", "with padded straps", "with a side bottle pocket",
             "with a broken zip", "fairly new", "worn at the corners"]),
    "phone": (15, [("phone", ["Samsung", "Redmi", "Vivo", "Oppo", "Realme", "OnePlus", "Apple"]),
                   ("feature phone", ["Nokia", "Jio", "itel"])],
              ["in a transparent cover", "in a black silicone cover", "with a flip cover",
               "with a cracked screen", "no cover", "screen guard peeling"]),
    "bottle": (12, [("water bottle", ["Milton", "Cello", "Borosil", "Decathlon", None]),
                    ("steel flask", ["Milton", "Borosil", None])],
               ["1 litre", "dented at the bottom", "with a flip lid", "with a carry loop"]),
    "umbrella": (10, [("umbrella", ["Popy", "John's", "Citizen", None]),
                      ("folding umbrella", ["Popy", None])],
                 ["with a curved handle", "with a wooden handle", "one rib bent"]),
    "wallet": (10, [("wallet", ["Woodland", "Tommy Hilfiger", "Wildhorn", None]),
                    ("purse", ["Baggit", "Lavie", None]), ("card holder", [None])],
               ["leather", "bifold", "with a zip around it", "faded at the edges"]),
    "keys": (8, [("bunch of keys", [None]), ("car key", ["Maruti Suzuki", "Hyundai", "Honda"]),
                 ("scooter key", ["Honda", "TVS", "Hero"])],
             ["on a steel ring", "with 3 keys", "with 5 keys", "with a remote fob"]),
    "clothing": (8, [("jacket", ["Puma", "Roadster", "Decathlon", None]), ("shawl", [None]),
                     ("cap", ["Nike", None]), ("school sweater", [None])],
                 ["size M", "size L", "woollen", "with a hood"]),
    "id_document": (6, [("Aadhaar card", [None]), ("PAN card", [None]),
                        ("college ID card", [None]), ("driving licence", [None])],
                    ["in a plastic sleeve", "laminated", "on a lanyard"]),
    "other": (6, [("earphones", ["boAt", "JBL", "Realme", None]),
                  ("tiffin box", ["Milton", "Signoraware", None]), ("book", [None]),
                  ("spectacles case", [None]), ("power bank", ["Mi", "Ambrane", "boAt"])],
              ["in a small pouch", "fairly new", "well used"]),
    "laptop": (3, [("laptop", ["Dell", "HP", "Lenovo", "Apple", "Asus"])],
               ["in a sleeve", "with stickers removed", "14 inch"]),
    "jewellery": (2, [("chain", [None]), ("anklet", [None]), ("bangle", [None]),
                      ("ring", [None])], ["thin", "in a small box", "slightly bent"]),
}  # fmt: skip

NAMES = ["Priya Sharma", "Rahul Verma", "Ananya Gupta", "Mohd. Imran", "Sneha Reddy",
         "Arjun Singh", "Kavita Nair", "Rohit Yadav", "Fatima Khan", "Vikram Mehta",
         "Deepa Iyer", "Gurpreet Kaur", "Aman Joshi", "Pooja Patel", "Sanjay Kumar"]  # fmt: skip
MARKS = ["a Doraemon sticker", "a scratch across the back", "a torn corner", "a coffee stain",
         "initials scratched near the clasp", "a keychain of the Taj Mahal",
         "a red thread tied on the handle", "a faded Delhi Capitals sticker",
         "a burn mark on one side", "tape wrapped around the strap"]  # fmt: skip
CONTENTS = {
    "bag": ["a lunch box and a notebook", "a charger and a black umbrella",
            "medicines in a pouch and a shawl", "office files in a blue folder",
            "a steel tiffin and gym clothes", "two textbooks and a geometry box"],
    "wallet": ["a library card and about 500 rupees", "two debit cards and a metro card",
               "a photo of a child and some coins", "a gym card and 200 rupees",
               "a temple prasad packet and a bus pass"],
    "keys": ["a small house key with a blue cap", "a locker key numbered 14",
             "a Godrej almirah key"],
    "other": ["a spare SIM tray pin", "a folded bill from a chemist", "a hair clip"],
}  # fmt: skip
LOCK_SCREENS = ["a photo of a baby", "Lord Ganesha", "a beach sunset", "a dog in a red collar",
                "a couple at India Gate", "a cricket team photo", "plain black"]  # fmt: skip
OTHER_DETAILS = ["a name tag reading 'Hostel B'", "a phone number written inside on tape",
                 "a receipt from Sarojini Nagar inside", "a hair tie around it"]  # fmt: skip


def _hidden_details(rng: random.Random, category: str) -> list[list[str]]:
    """1 to 3 details an owner would know and the public summary never shows."""
    pool: list[list[str]] = [["marks", rng.choice(MARKS)], ["other", rng.choice(OTHER_DETAILS)]]
    if category in CONTENTS:
        pool.append(["contents", rng.choice(CONTENTS[category])])
    if category in ("bag", "bottle", "umbrella", "clothing", "id_document", "other"):
        pool.append(["written_name", rng.choice(NAMES)])
    if category in ("phone", "laptop"):
        pool.append(["lock_screen", rng.choice(LOCK_SCREENS)])
        pool.append(["serial_number", f"{rng.choice('CFHRS')}{rng.randrange(10**9, 10**10)}"])
    if category in ("id_document", "wallet"):
        pool.append(["id_number_last4", f"{rng.randrange(10000):04d}"])
    return rng.sample(pool, k=min(len(pool), rng.choice((1, 2, 2, 3))))


def inventory(n: int = 300, seed: int = 7) -> list[dict]:
    rng = random.Random(seed)
    slugs = list(CATEGORIES)
    items = []
    for _ in range(n):
        category = rng.choices(slugs, weights=[CATEGORIES[s][0] for s in slugs])[0]
        _, things, features = CATEGORIES[category]
        thing, brands = rng.choice(things)
        brand = rng.choice(brands)
        colour = rng.choice(COLOURS_FOR.get(category, COLOURS))
        counter = rng.choices(list(COUNTERS), weights=list(COUNTERS.values()))[0]
        summary = " ".join(w for w in (colour.capitalize(), brand, thing) if w)
        items.append(
            {
                "counter": counter,
                "days_ago": rng.randrange(45),
                "time": f"{rng.randrange(7, 23):02d}:{rng.randrange(60):02d}",
                "category_slug": category,
                "colour": colour,
                "brand": brand,
                "public_summary": f"{summary}, {rng.choice(features)}",
                "found_location": rng.choice(RAIL_PLACES if counter in RAILWAY else METRO_PLACES),
                "shelf_location": f"Shelf {rng.choice('ABCD')}{rng.randrange(1, 6)}",
                "hidden_details": _hidden_details(rng, category),
            }
        )
    return items


if __name__ == "__main__":
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text("".join(json.dumps(item) + "\n" for item in inventory()))
    print(f"Wrote {OUT}")
