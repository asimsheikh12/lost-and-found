"""Supervisors cover every operator, so they no longer belong to one.

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-21
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0008"
down_revision: str | None = "0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("staff_accounts", "transit_operator_id", nullable=True)
    op.execute("UPDATE staff_accounts SET transit_operator_id = NULL WHERE role = 'supervisor'")
    op.create_check_constraint(
        op.f("ck_staff_accounts_transit_operator_matches_role"),
        "staff_accounts",
        "(role = 'counter_staff') = (transit_operator_id IS NOT NULL)",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_staff_accounts_transit_operator_matches_role"), "staff_accounts", type_="check"
    )
    # Which operator each supervisor had is gone, so they all get the first one.
    op.execute(
        "UPDATE staff_accounts SET transit_operator_id ="
        " (SELECT id FROM transit_operators ORDER BY name LIMIT 1) WHERE role = 'supervisor'"
    )
    op.alter_column("staff_accounts", "transit_operator_id", nullable=False)
