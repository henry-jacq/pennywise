"""add assignments, valuations, spread expenses and tags"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "assignments",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("assigned_on", sa.Date(), nullable=False),
        sa.Column("after_month", sa.String(length=7), nullable=False),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("goal_id", sa.Integer(), nullable=True),
        sa.Column("envelope_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("after_month ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'", name=op.f("ck_assignments_after_month_format")),
        sa.CheckConstraint("amount_paise > 0", name=op.f("ck_assignments_amount_positive")),
        sa.CheckConstraint("num_nonnulls(goal_id, envelope_id) = 1", name=op.f("ck_assignments_one_target")),
        sa.ForeignKeyConstraint(["envelope_id"], ["dbo.envelopes.id"], name=op.f("fk_assignments_envelope_id")),
        sa.ForeignKeyConstraint(["goal_id"], ["dbo.goals.id"], name=op.f("fk_assignments_goal_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_assignments")),
        schema="dbo",
    )
    op.create_index(op.f("ix_assignments_after_month"), "assignments", ["after_month"], unique=False, schema="dbo")

    op.create_table(
        "valuations",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("valued_on", sa.Date(), nullable=False),
        sa.Column("value_paise", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("value_paise >= 0", name=op.f("ck_valuations_value_non_negative")),
        sa.ForeignKeyConstraint(["account_id"], ["dbo.accounts.id"], name=op.f("fk_valuations_account_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_valuations")),
        sa.UniqueConstraint("account_id", "valued_on", name="uq_valuation_day"),
        schema="dbo",
    )
    op.create_index(op.f("ix_valuations_account_id"), "valuations", ["account_id"], unique=False, schema="dbo")

    op.add_column("allocation_plans", sa.Column("left_over_paise", sa.BigInteger(), nullable=True), schema="dbo")
    op.add_column("goal_contributions", sa.Column("assignment_id", sa.Integer(), nullable=True), schema="dbo")
    op.create_unique_constraint(op.f("uq_goal_contributions_assignment_id"), "goal_contributions", ["assignment_id"], schema="dbo")
    op.create_foreign_key(
        op.f("fk_goal_contributions_assignment_id"),
        "goal_contributions",
        "assignments",
        ["assignment_id"],
        ["id"],
        source_schema="dbo",
        referent_schema="dbo",
    )
    op.add_column("transactions", sa.Column("spread_months", sa.Integer(), nullable=True), schema="dbo")
    op.add_column("transactions", sa.Column("tags", sa.ARRAY(sa.String(length=30)), nullable=True), schema="dbo")
    # Alembic does not notice a check added to an existing table, so this one is written by hand.
    op.create_check_constraint(
        op.f("ck_transactions_spread_months_several"),
        "transactions",
        "spread_months IS NULL OR spread_months > 1",
        schema="dbo",
    )


def downgrade() -> None:
    op.drop_constraint(op.f("ck_transactions_spread_months_several"), "transactions", schema="dbo", type_="check")
    op.drop_column("transactions", "tags", schema="dbo")
    op.drop_column("transactions", "spread_months", schema="dbo")
    op.drop_constraint(op.f("fk_goal_contributions_assignment_id"), "goal_contributions", schema="dbo", type_="foreignkey")
    op.drop_constraint(op.f("uq_goal_contributions_assignment_id"), "goal_contributions", schema="dbo", type_="unique")
    op.drop_column("goal_contributions", "assignment_id", schema="dbo")
    op.drop_column("allocation_plans", "left_over_paise", schema="dbo")
    op.drop_index(op.f("ix_valuations_account_id"), table_name="valuations", schema="dbo")
    op.drop_table("valuations", schema="dbo")
    op.drop_index(op.f("ix_assignments_after_month"), table_name="assignments", schema="dbo")
    op.drop_table("assignments", schema="dbo")
