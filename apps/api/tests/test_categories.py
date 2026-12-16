import re

import pytest

from core.lostfound.categories import CATEGORIES, DETAIL_KINDS, PROOF_FOR_VALUABLES_INSIDE

KEY = re.compile(r"^[a-z][a-z0-9_]*$")


def test_slugs_match_the_design():
    assert set(CATEGORIES) == {
        "phone",
        "wallet",
        "bag",
        "keys",
        "id_document",
        "laptop",
        "bottle",
        "umbrella",
        "clothing",
        "jewellery",
        "other",
    }


@pytest.mark.parametrize("slug", CATEGORIES)
def test_every_category_is_complete(slug: str):
    category = CATEGORIES[slug]
    assert category.display_name
    assert category.next_steps and all(category.next_steps)

    keys = [key for key, _ in category.proof_checklist]
    assert keys, "staff need at least one proof item"
    assert len(keys) == len(set(keys))
    assert all(KEY.match(key) for key in keys)
    assert PROOF_FOR_VALUABLES_INSIDE[0] not in keys, "that key is shared across categories"

    assert set(category.question_templates) == set(DETAIL_KINDS)
    assert all(category.question_templates.values())


def test_overrides():
    assert CATEGORIES["id_document"].photo_retention_days == 7
    assert {slug for slug, c in CATEGORIES.items() if c.photo_retention_days is not None} == {
        "id_document"
    }
    assert {slug for slug, c in CATEGORIES.items() if c.min_details_for_likely_owner == 1} == {
        "umbrella",
        "bottle",
    }
    assert "IMEI" in CATEGORIES["phone"].question_templates["serial_number"]


def test_categories_cannot_be_changed_at_runtime():
    with pytest.raises(TypeError):
        CATEGORIES["new"] = CATEGORIES["other"]  # type: ignore[index]
    with pytest.raises(TypeError):
        CATEGORIES["phone"].question_templates["marks"] = "changed"  # type: ignore[index]
