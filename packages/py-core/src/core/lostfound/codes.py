"""Claim codes (C-K7Q-3MP) and report codes (R-4MX-9TP). Random, so nobody can step through them,
and never evidence of ownership. Also how staff see an email."""

import secrets
from typing import Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0, O, 1, I or L


def show_code(code: str) -> str:
    """CK7Q3MP -> C-K7Q-3MP."""
    return f"{code[0]}-{code[1:4]}-{code[4:]}"


def normalize_code(typed: str) -> str:
    """What staff type ("c-k7q-3mp ") to how codes are stored ("CK7Q3MP")."""
    return "".join(ch for ch in typed.upper() if ch.isalnum())


async def new_code(
    session: AsyncSession, prefix: Literal["C", "R"], column: InstrumentedAttribute[str]
) -> str:
    """A code `column` doesn't hold yet."""
    while True:  # about 900 million codes, so a retry is rare
        code = prefix + "".join(secrets.choice(_ALPHABET) for _ in range(6))
        if await session.scalar(select(column).where(column == code)) is None:
            return code


def mask_email(email: str) -> str:
    """asha.verma@example.com -> a***@example.com: enough to tell claimants apart. A deleted
    account's placeholder has no @."""
    name, at, domain = email.partition("@")
    if not at:
        return "deleted account"
    return f"{name[:1]}***@{domain}"
