"""Staff can show passengers one photo of an item.

Revision ID: 0010
Revises: 0009
Create Date: 2026-12-21
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010"
down_revision: str | None = "0009"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("found_items", sa.Column("public_photo_id", sa.Uuid(), nullable=True))
    op.create_foreign_key(
        op.f("fk_found_items_public_photo_id_found_item_photos"),
        "found_items",
        "found_item_photos",
        ["public_photo_id"],
        ["id"],
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("fk_found_items_public_photo_id_found_item_photos"), "found_items", type_="foreignkey"
    )
    op.drop_column("found_items", "public_photo_id")
