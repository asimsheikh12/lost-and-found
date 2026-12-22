"""Item categories (CAPSTONE_ARCHITECTURE.md section 5.6).

Categories live in code, not in a table: their checklists, question templates and next steps
are text we write and review. The `category_slug` CHECK constraints are built from CATEGORIES.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal, get_args

# Written out as Literal types so type checkers know the allowed values; the tuples follow.
DetailKind = Literal[
    "contents",
    "marks",
    "written_name",
    "serial_number",
    "id_number_last4",
    "lock_screen",
    "other",
]
DETAIL_KINDS: tuple[DetailKind, ...] = get_args(DetailKind)
CategorySlug = Literal[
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
]

# Staff pick this to send a claimant back for proof of something inside the item,
# so the claim page never names what was found inside (section 10).
PROOF_FOR_VALUABLES_INSIDE = (
    "proof_for_valuables_inside",
    "Proof for any valuables inside (unlocking, box or bill)",
)

_DEFAULT_TEMPLATES = {
    "contents": "What was inside it or attached to it?",
    "marks": "Describe any marks, damage or stickers on it.",
    "written_name": "What name is written on it?",
    "serial_number": "What is its serial number?",
    "id_number_last4": "What are the last 4 digits of the number on it?",
    "lock_screen": "Describe its lock screen or wallpaper.",
    "other": "Describe something about it that only the owner would know.",
}


def _templates(**overrides: str) -> Mapping[str, str]:
    return MappingProxyType({**_DEFAULT_TEMPLATES, **overrides})


_DETAILED_DESCRIPTION = (("detailed_description", "Give a detailed description"),)
_POLICE_REPORT = (
    "If it was valuable, file a lost property report with the police. "
    "Many state police forces accept these online."
)
_SEARCH_AGAIN = "Items often arrive later. Search again in a few days."


@dataclass(frozen=True)
class Category:
    display_name: str
    proof_checklist: tuple[
        tuple[str, str], ...
    ]  # (key, label) pairs. Staff tick them, claimants read them
    next_steps: tuple[str, ...]  # "Other things you can do", shown to someone still looking
    question_templates: Mapping[str, str] = MappingProxyType(_DEFAULT_TEMPLATES)
    min_details_for_likely_owner: int = 2
    photo_retention_days: int | None = None  # None: the operator's period applies
    # False where a photo gives away what owners are asked, or shows personal data.
    photo_can_be_public: bool = True


CATEGORIES: Mapping[str, Category] = MappingProxyType(
    {
        "phone": Category(
            display_name="Phone or tablet",
            photo_can_be_public=False,
            proof_checklist=(
                ("unlocked_in_front_of_staff", "Unlock it in front of staff"),
                ("imei_from_box_or_carrier", "Show the IMEI from the box or carrier"),
            ),
            next_steps=(
                (
                    "Block the phone on the government's CEIR portal, Sanchar Saathi "
                    "(sancharsaathi.gov.in). It asks for a police report number."
                ),
                "File a police report about the lost phone.",
                "Ask your mobile operator for a replacement SIM so nobody can use your number.",
            ),
            question_templates=_templates(
                serial_number="What is the phone's IMEI number? It's on the box or the bill."
            ),
        ),
        "wallet": Category(
            display_name="Wallet or purse",
            photo_can_be_public=False,
            proof_checklist=(
                ("photo_id_matches_card_inside", "Photo ID whose name matches a card inside"),
            ),
            next_steps=(
                "Call your bank to block your debit and credit cards.",
                "If it held ID cards, apply for duplicates through the offices that issued them.",
                _POLICE_REPORT,
            ),
        ),
        "bag": Category(
            display_name="Bag",
            proof_checklist=(
                (
                    "contents_described_and_checked",
                    "Describe the contents, then check them together with staff",
                ),
            ),
            next_steps=(_POLICE_REPORT,),
        ),
        "keys": Category(
            display_name="Keys",
            proof_checklist=(("keyring_described", "Describe the keyring"),),
            next_steps=("If they include house or vehicle keys, think about changing the locks.",),
        ),
        "id_document": Category(
            display_name="ID document",
            photo_can_be_public=False,
            proof_checklist=(
                (
                    "collector_id_matches_document",
                    "The collector's own photo ID, with the same name as the document",
                ),
            ),
            next_steps=(
                (
                    "Apply for a duplicate from the office that issued it: UIDAI for Aadhaar, "
                    "the Income Tax Department for PAN, or your state transport office for a "
                    "driving licence."
                ),
                "File a police report. Some offices ask for one before issuing a duplicate.",
            ),
            question_templates=_templates(written_name="What name is printed on it?"),
            photo_retention_days=7,
        ),
        "laptop": Category(
            display_name="Laptop",
            photo_can_be_public=False,
            proof_checklist=(("logged_in_in_front_of_staff", "Log in in front of staff"),),
            next_steps=(
                "Change the passwords of accounts you were signed in to on the laptop.",
                _POLICE_REPORT,
            ),
            question_templates=_templates(
                serial_number="What is the laptop's serial number? It's on the box or the bill."
            ),
        ),
        "bottle": Category(
            display_name="Bottle or flask",
            proof_checklist=_DETAILED_DESCRIPTION,
            next_steps=(_SEARCH_AGAIN,),
            min_details_for_likely_owner=1,
        ),
        "umbrella": Category(
            display_name="Umbrella",
            proof_checklist=_DETAILED_DESCRIPTION,
            next_steps=(_SEARCH_AGAIN,),
            min_details_for_likely_owner=1,
        ),
        "clothing": Category(
            display_name="Clothing",
            proof_checklist=_DETAILED_DESCRIPTION,
            next_steps=(_SEARCH_AGAIN,),
        ),
        "jewellery": Category(
            display_name="Jewellery or watch",
            proof_checklist=(
                ("photo_from_before_loss", "A photo of the item from before it was lost"),
                ("receipt", "A receipt"),
                *_DETAILED_DESCRIPTION,
            ),
            next_steps=(_POLICE_REPORT,),
        ),
        "other": Category(
            display_name="Something else",
            proof_checklist=(
                ("photo_from_before_loss", "A photo of the item from before it was lost"),
                ("receipt", "A receipt"),
                *_DETAILED_DESCRIPTION,
            ),
            next_steps=(_POLICE_REPORT, "Ask at other stations along your route."),
        ),
    }
)

if set(CATEGORIES) != set(get_args(CategorySlug)):
    raise RuntimeError("CategorySlug and CATEGORIES must list the same categories")

# Every proof item staff can tick or ask for, from any category: a bag can hold a phone, and
# staff then check the phone's proof too (section 10).
PROOF_LABELS: Mapping[str, str] = MappingProxyType(
    {key: label for c in CATEGORIES.values() for key, label in c.proof_checklist}
    | dict([PROOF_FOR_VALUABLES_INSIDE])
)
