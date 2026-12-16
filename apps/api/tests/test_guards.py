import pytest

from core.lostfound.guards import leaking_fields, leaks


@pytest.mark.parametrize(
    ("public", "hidden", "expected"),
    [
        ("Blue bag with Priya Sharma written inside", "Priya Sharma", True),
        ("Blue bag, PRIYA SHARMAA on the tag", "priya sharma", True),  # case and a typo
        ("Black wallet with a Doraemon sticker", "a Doraemon sticker", True),  # filler word
        ("Phone, serial C2033639716", "C2033639716", True),
        ("Black Wildcraft backpack", "a Doraemon sticker", False),
        ("Red umbrella", "Priya", False),
        ("Red umbrella", "", False),
    ],
)
def test_leaks(public, hidden, expected):
    assert leaks(public, hidden) is expected


def test_leaking_fields_names_each_bad_field():
    public = {"public_summary": "Wallet of Rahul Verma", "brand": "Woodland", "colour": None}
    assert leaking_fields(public, ["Rahul Verma", "woodland"]) == ["public_summary", "brand"]
