"""link goals to accounts and explain changed values"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("goals", sa.Column("account_id", sa.Integer(), nullable=True), schema="dbo")
    op.create_unique_constraint(op.f("uq_goals_account_id"), "goals", ["account_id"], schema="dbo")
    op.create_foreign_key(
        op.f("fk_goals_account_id"),
        "goals",
        "accounts",
        ["account_id"],
        ["id"],
        source_schema="dbo",
        referent_schema="dbo",
    )
    op.add_column("valuations", sa.Column("note", sa.Text(), nullable=True), schema="dbo")


def downgrade() -> None:
    op.drop_column("valuations", "note", schema="dbo")
    op.drop_constraint(op.f("fk_goals_account_id"), "goals", schema="dbo", type_="foreignkey")
    op.drop_constraint(op.f("uq_goals_account_id"), "goals", schema="dbo", type_="unique")
    op.drop_column("goals", "account_id", schema="dbo")
