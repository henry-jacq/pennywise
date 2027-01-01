"""replace envelopes and assignments with one reserve, and let subscriptions invest"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

from app.services.envelope_upgrade import move_envelopes_to_reserve

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_TABLES = [
    "envelopes",
    "assignments",
    "allocation_plans",
    "plan_lines",
    "transactions",
    "goal_contributions",
]


def upgrade() -> None:
    op.create_table(
        "reserve_entries",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("entry_date", sa.Date(), nullable=False),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("month", sa.String(length=7), nullable=True),
        sa.Column("transaction_id", sa.Integer(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("month ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'", name=op.f("ck_reserve_entries_month_format")),
        sa.CheckConstraint("amount_paise <> 0", name=op.f("ck_reserve_entries_amount_non_zero")),
        sa.ForeignKeyConstraint(["transaction_id"], ["dbo.transactions.id"], name=op.f("fk_reserve_entries_transaction_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_reserve_entries")),
        sa.UniqueConstraint("month", name=op.f("uq_reserve_entries_month")),
        sa.UniqueConstraint("transaction_id", name=op.f("uq_reserve_entries_transaction_id")),
        schema="dbo",
    )
    op.create_index(op.f("ix_reserve_entries_entry_date"), "reserve_entries", ["entry_date"], unique=False, schema="dbo")

    op.add_column("goal_contributions", sa.Column("reserve_entry_id", sa.Integer(), nullable=True), schema="dbo")
    op.create_unique_constraint(op.f("uq_goal_contributions_reserve_entry_id"), "goal_contributions", ["reserve_entry_id"], schema="dbo")
    op.create_foreign_key(
        op.f("fk_goal_contributions_reserve_entry_id"),
        "goal_contributions",
        "reserve_entries",
        ["reserve_entry_id"],
        ["id"],
        source_schema="dbo",
        referent_schema="dbo",
    )
    # The default only fills the plans that exist now.
    op.add_column("allocation_plans", sa.Column("reserve_paise", sa.BigInteger(), server_default="0", nullable=False), schema="dbo")
    op.alter_column("allocation_plans", "reserve_paise", server_default=None, schema="dbo")
    op.create_check_constraint(op.f("ck_allocation_plans_reserve_non_negative"), "allocation_plans", "reserve_paise >= 0", schema="dbo")

    _move_data()

    op.drop_column("goal_contributions", "assignment_id", schema="dbo")
    op.drop_column("transactions", "envelope_id", schema="dbo")
    op.drop_column("allocation_plans", "left_over_paise", schema="dbo")
    op.drop_column("allocation_plans", "flexible_income_paise", schema="dbo")
    op.drop_table("assignments", schema="dbo")
    op.drop_table("envelopes", schema="dbo")

    op.drop_constraint(op.f("ck_plan_lines_plan_target_type"), "plan_lines", schema="dbo", type_="check")
    op.alter_column("plan_lines", "target_type", type_=sa.String(length=10), schema="dbo")
    op.create_check_constraint(
        op.f("ck_plan_lines_plan_target_type"),
        "plan_lines",
        "target_type IN ('category', 'goal', 'investment')",
        schema="dbo",
    )

    op.alter_column("subscriptions", "category_id", nullable=True, schema="dbo")
    op.add_column("subscriptions", sa.Column("investment_id", sa.Integer(), nullable=True), schema="dbo")
    op.create_foreign_key(
        op.f("fk_subscriptions_investment_id"),
        "subscriptions",
        "accounts",
        ["investment_id"],
        ["id"],
        source_schema="dbo",
        referent_schema="dbo",
    )
    op.create_check_constraint(op.f("ck_subscriptions_one_purpose"), "subscriptions", "num_nonnulls(category_id, investment_id) = 1", schema="dbo")


def downgrade() -> None:
    raise NotImplementedError("The envelopes cannot be rebuilt. Load a backup from before the reserve")


def _move_data() -> None:
    connection = op.get_bind()
    old = {
        name: [dict(row) for row in connection.execute(sa.text(f"SELECT * FROM dbo.{name} ORDER BY id")).mappings()]
        for name in OLD_TABLES
    }
    if not old["envelopes"] and not old["allocation_plans"]:
        return
    new = move_envelopes_to_reserve(old)

    for entry in new["reserve_entries"]:
        columns = ", ".join(entry)
        values = ", ".join(f":{name}" for name in entry)
        connection.execute(sa.text(f"INSERT INTO dbo.reserve_entries ({columns}) VALUES ({values})"), entry)
    connection.execute(
        sa.text(
            "SELECT setval(pg_get_serial_sequence('dbo.reserve_entries', 'id'), max(id)) "
            "FROM dbo.reserve_entries HAVING max(id) IS NOT NULL"
        )
    )
    # updated_at is not touched: these rows did not change for the user.
    for plan in new["allocation_plans"]:
        connection.execute(sa.text("UPDATE dbo.allocation_plans SET reserve_paise = :reserve_paise WHERE id = :id"), plan)
    for contribution in new["goal_contributions"]:
        connection.execute(
            sa.text("UPDATE dbo.goal_contributions SET reserve_entry_id = :reserve_entry_id WHERE id = :id"), contribution
        )
    connection.execute(sa.text("DELETE FROM dbo.plan_lines WHERE target_type = 'envelope'"))
