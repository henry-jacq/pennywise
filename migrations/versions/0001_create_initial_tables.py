"""create initial tables"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "accounts",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=50), nullable=False),
        sa.Column("type", sa.Enum("bank", "cash", "wallet", "broker", "credit_card", name="account_type", native_enum=False, create_constraint=True, schema="dbo"), nullable=False),
        sa.Column("opening_balance_paise", sa.BigInteger(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_accounts")),
        schema="dbo",
    )
    op.create_index(op.f("ix_accounts_name"), "accounts", ["name"], unique=True, schema="dbo")
    op.create_table(
        "allocation_plans",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("month", sa.String(length=7), nullable=False),
        sa.Column("allocatable_income_paise", sa.BigInteger(), nullable=False),
        sa.Column("flexible_income_paise", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.Enum("draft", "active", "closed", name="plan_status", native_enum=False, create_constraint=True, schema="dbo"), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("month ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'", name=op.f("ck_allocation_plans_month_format")),
        sa.CheckConstraint("allocatable_income_paise >= 0", name=op.f("ck_allocation_plans_allocatable_non_negative")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_allocation_plans")),
        schema="dbo",
    )
    op.create_index(op.f("ix_allocation_plans_month"), "allocation_plans", ["month"], unique=True, schema="dbo")
    op.create_table(
        "expense_categories",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("parent_id", sa.Integer(), nullable=True),
        sa.Column("kind", sa.Enum("essential", "discretionary", "savings", "investment", name="category_kind", native_enum=False, create_constraint=True, schema="dbo"), nullable=False),
        sa.Column("is_amortized", sa.Boolean(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["parent_id"], ["dbo.expense_categories.id"], name=op.f("fk_expense_categories_parent_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_expense_categories")),
        schema="dbo",
    )
    op.create_index(op.f("ix_expense_categories_name"), "expense_categories", ["name"], unique=True, schema="dbo")
    op.create_table(
        "goals",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("kind", sa.Enum("emergency_fund", "investment", "purchase", name="goal_kind", native_enum=False, create_constraint=True, schema="dbo"), nullable=False),
        sa.Column("target_amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("current_amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("monthly_contribution_paise", sa.BigInteger(), nullable=False),
        sa.Column("target_date", sa.Date(), nullable=True),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("target_amount_paise > 0", name=op.f("ck_goals_target_positive")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_goals")),
        schema="dbo",
    )
    op.create_index(op.f("ix_goals_name"), "goals", ["name"], unique=True, schema="dbo")
    op.create_table(
        "envelopes",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("category_id", sa.Integer(), nullable=False),
        sa.Column("monthly_contribution_paise", sa.BigInteger(), nullable=False),
        sa.Column("target_balance_paise", sa.BigInteger(), nullable=True),
        sa.Column("current_balance_paise", sa.BigInteger(), nullable=False),
        sa.Column("allow_negative", sa.Boolean(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("monthly_contribution_paise >= 0", name=op.f("ck_envelopes_contribution_non_negative")),
        sa.ForeignKeyConstraint(["category_id"], ["dbo.expense_categories.id"], name=op.f("fk_envelopes_category_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_envelopes")),
        schema="dbo",
    )
    op.create_index(op.f("ix_envelopes_name"), "envelopes", ["name"], unique=True, schema="dbo")
    op.create_table(
        "income_sources",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("kind", sa.Enum("salary", "rent", "interest", "other", name="income_kind", native_enum=False, create_constraint=True, schema="dbo"), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("expected_amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("cadence", sa.Enum("monthly", "quarterly", "annual", "irregular", name="income_cadence", native_enum=False, create_constraint=True, schema="dbo"), nullable=False),
        sa.Column("allocation_policy", sa.Enum("allocated", "flexible", name="allocation_policy", native_enum=False, create_constraint=True, schema="dbo"), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("expected_amount_paise >= 0", name=op.f("ck_income_sources_expected_amount_non_negative")),
        sa.ForeignKeyConstraint(["account_id"], ["dbo.accounts.id"], name=op.f("fk_income_sources_account_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_income_sources")),
        schema="dbo",
    )
    op.create_index(op.f("ix_income_sources_name"), "income_sources", ["name"], unique=True, schema="dbo")
    op.create_table(
        "plan_lines",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("plan_id", sa.Integer(), nullable=False),
        sa.Column("target_type", sa.Enum("category", "envelope", "goal", name="plan_target_type", native_enum=False, create_constraint=True, schema="dbo"), nullable=False),
        sa.Column("target_id", sa.Integer(), nullable=False),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.CheckConstraint("amount_paise >= 0", name=op.f("ck_plan_lines_line_non_negative")),
        sa.ForeignKeyConstraint(["plan_id"], ["dbo.allocation_plans.id"], name=op.f("fk_plan_lines_plan_id"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_plan_lines")),
        sa.UniqueConstraint("plan_id", "target_type", "target_id", name="uq_plan_target"),
        schema="dbo",
    )
    op.create_index(op.f("ix_plan_lines_plan_id"), "plan_lines", ["plan_id"], unique=False, schema="dbo")
    op.create_table(
        "subscriptions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("provider", sa.String(length=80), nullable=True),
        sa.Column("category_id", sa.Integer(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("billing_interval_count", sa.Integer(), nullable=False),
        sa.Column("billing_interval_unit", sa.Enum("day", "week", "month", "year", name="billing_interval_unit", native_enum=False, create_constraint=True, schema="dbo"), nullable=False),
        sa.Column("coverage_months", sa.Numeric(precision=5, scale=2), nullable=False),
        sa.Column("anchor_date", sa.Date(), nullable=False),
        sa.Column("payment_mode", sa.Enum("auto_debit", "manual_recharge", "upi_mandate", "card", "cash", name="payment_mode", native_enum=False, create_constraint=True, schema="dbo"), nullable=False),
        sa.Column("auto_renew", sa.Boolean(), nullable=False),
        sa.Column("status", sa.Enum("trial", "active", "paused", "cancelled", "lapsed", name="subscription_status", native_enum=False, create_constraint=True, schema="dbo"), nullable=False),
        sa.Column("trial_end_date", sa.Date(), nullable=True),
        sa.Column("grace_days", sa.Integer(), nullable=False),
        sa.Column("lapse_impact", sa.Enum("none", "service_stops", "penalty", "data_loss", name="lapse_impact", native_enum=False, create_constraint=True, schema="dbo"), nullable=False),
        sa.Column("reminder_days_before", sa.Integer(), nullable=False),
        sa.Column("utilization", sa.Integer(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("cancelled_at", sa.Date(), nullable=True),
        sa.Column("cancellation_reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("billing_interval_count > 0", name=op.f("ck_subscriptions_billing_interval_positive")),
        sa.CheckConstraint("coverage_months > 0", name=op.f("ck_subscriptions_coverage_months_positive")),
        sa.CheckConstraint("grace_days >= 0", name=op.f("ck_subscriptions_grace_days_non_negative")),
        sa.CheckConstraint("utilization IS NULL OR (utilization BETWEEN 1 AND 5)", name=op.f("ck_subscriptions_utilization_in_range")),
        sa.ForeignKeyConstraint(["account_id"], ["dbo.accounts.id"], name=op.f("fk_subscriptions_account_id")),
        sa.ForeignKeyConstraint(["category_id"], ["dbo.expense_categories.id"], name=op.f("fk_subscriptions_category_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_subscriptions")),
        schema="dbo",
    )
    op.create_index(op.f("ix_subscriptions_name"), "subscriptions", ["name"], unique=True, schema="dbo")
    op.create_index(op.f("ix_subscriptions_status"), "subscriptions", ["status"], unique=False, schema="dbo")
    op.create_table(
        "subscription_prices",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("subscription_id", sa.Integer(), nullable=False),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("reason", sa.Enum("initial", "hike", "promo", "plan_change", "discount_expiry", name="price_change_reason", native_enum=False, create_constraint=True, schema="dbo"), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("amount_paise >= 0", name=op.f("ck_subscription_prices_price_non_negative")),
        sa.CheckConstraint("effective_to IS NULL OR effective_to >= effective_from", name=op.f("ck_subscription_prices_price_window_ordered")),
        sa.ForeignKeyConstraint(["subscription_id"], ["dbo.subscriptions.id"], name=op.f("fk_subscription_prices_subscription_id"), ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_subscription_prices")),
        sa.UniqueConstraint("subscription_id", "effective_from", name="uq_price_window_start"),
        schema="dbo",
    )
    op.create_index("ix_subscription_prices_lookup", "subscription_prices", ["subscription_id", "effective_from"], unique=False, schema="dbo")
    op.create_index(op.f("ix_subscription_prices_subscription_id"), "subscription_prices", ["subscription_id"], unique=False, schema="dbo")
    op.create_table(
        "transactions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("txn_date", sa.Date(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("direction", sa.Enum("inflow", "outflow", "transfer", name="txn_direction", native_enum=False, create_constraint=True, schema="dbo"), nullable=False),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("category_id", sa.Integer(), nullable=True),
        sa.Column("envelope_id", sa.Integer(), nullable=True),
        sa.Column("subscription_id", sa.Integer(), nullable=True),
        sa.Column("income_source_id", sa.Integer(), nullable=True),
        sa.Column("counter_account_id", sa.Integer(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_reconciled", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("(direction <> 'transfer') OR (counter_account_id IS NOT NULL)", name=op.f("ck_transactions_transfer_needs_counter_account")),
        sa.CheckConstraint("amount_paise > 0", name=op.f("ck_transactions_amount_positive")),
        sa.CheckConstraint("counter_account_id IS NULL OR counter_account_id <> account_id", name=op.f("ck_transactions_transfer_accounts_differ")),
        sa.ForeignKeyConstraint(["account_id"], ["dbo.accounts.id"], name=op.f("fk_transactions_account_id")),
        sa.ForeignKeyConstraint(["category_id"], ["dbo.expense_categories.id"], name=op.f("fk_transactions_category_id")),
        sa.ForeignKeyConstraint(["counter_account_id"], ["dbo.accounts.id"], name=op.f("fk_transactions_counter_account_id")),
        sa.ForeignKeyConstraint(["envelope_id"], ["dbo.envelopes.id"], name=op.f("fk_transactions_envelope_id")),
        sa.ForeignKeyConstraint(["income_source_id"], ["dbo.income_sources.id"], name=op.f("fk_transactions_income_source_id")),
        sa.ForeignKeyConstraint(["subscription_id"], ["dbo.subscriptions.id"], name=op.f("fk_transactions_subscription_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_transactions")),
        schema="dbo",
    )
    op.create_index(op.f("ix_transactions_txn_date"), "transactions", ["txn_date"], unique=False, schema="dbo")
    op.create_table(
        "billing_cycles",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("subscription_id", sa.Integer(), nullable=False),
        sa.Column("cycle_index", sa.Integer(), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("expected_amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.Enum("upcoming", "due", "paid", "skipped", "missed", "refunded", name="cycle_status", native_enum=False, create_constraint=True, schema="dbo"), nullable=False),
        sa.Column("transaction_id", sa.Integer(), nullable=True),
        sa.Column("actual_amount_paise", sa.BigInteger(), nullable=True),
        sa.Column("paid_on", sa.Date(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("cycle_index > 0", name=op.f("ck_billing_cycles_cycle_index_positive")),
        sa.CheckConstraint("expected_amount_paise >= 0", name=op.f("ck_billing_cycles_expected_amount_non_negative")),
        sa.CheckConstraint("period_end >= period_start", name=op.f("ck_billing_cycles_cycle_window_ordered")),
        sa.ForeignKeyConstraint(["subscription_id"], ["dbo.subscriptions.id"], name=op.f("fk_billing_cycles_subscription_id"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["transaction_id"], ["dbo.transactions.id"], name=op.f("fk_billing_cycles_transaction_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_billing_cycles")),
        sa.UniqueConstraint("subscription_id", "cycle_index", name="uq_cycle_index"),
        sa.UniqueConstraint("transaction_id", name=op.f("uq_billing_cycles_transaction_id")),
        schema="dbo",
    )
    op.create_index(op.f("ix_billing_cycles_due_date"), "billing_cycles", ["due_date"], unique=False, schema="dbo")
    op.create_index(op.f("ix_billing_cycles_status"), "billing_cycles", ["status"], unique=False, schema="dbo")
    op.create_index(op.f("ix_billing_cycles_subscription_id"), "billing_cycles", ["subscription_id"], unique=False, schema="dbo")
    op.create_table(
        "goal_contributions",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("goal_id", sa.Integer(), nullable=False),
        sa.Column("transaction_id", sa.Integer(), nullable=True),
        sa.Column("month", sa.String(length=7), nullable=False),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("month ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'", name=op.f("ck_goal_contributions_month_format")),
        sa.CheckConstraint("amount_paise <> 0", name=op.f("ck_goal_contributions_contribution_non_zero")),
        sa.ForeignKeyConstraint(["goal_id"], ["dbo.goals.id"], name=op.f("fk_goal_contributions_goal_id"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["transaction_id"], ["dbo.transactions.id"], name=op.f("fk_goal_contributions_transaction_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_goal_contributions")),
        schema="dbo",
    )
    op.create_index(op.f("ix_goal_contributions_goal_id"), "goal_contributions", ["goal_id"], unique=False, schema="dbo")
    op.create_index(op.f("ix_goal_contributions_month"), "goal_contributions", ["month"], unique=False, schema="dbo")
    op.create_table(
        "accruals",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("source_type", sa.Enum("subscription", "one_off", name="accrual_source_type", native_enum=False, create_constraint=True, schema="dbo"), nullable=False),
        sa.Column("source_id", sa.Integer(), nullable=False),
        sa.Column("billing_cycle_id", sa.Integer(), nullable=True),
        sa.Column("category_id", sa.Integer(), nullable=True),
        sa.Column("month", sa.String(length=7), nullable=False),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("month ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'", name=op.f("ck_accruals_month_format")),
        sa.ForeignKeyConstraint(["billing_cycle_id"], ["dbo.billing_cycles.id"], name=op.f("fk_accruals_billing_cycle_id"), ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["category_id"], ["dbo.expense_categories.id"], name=op.f("fk_accruals_category_id")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_accruals")),
        schema="dbo",
    )
    op.create_index(op.f("ix_accruals_month"), "accruals", ["month"], unique=False, schema="dbo")
    op.create_index("ix_accruals_source", "accruals", ["source_type", "source_id", "month"], unique=False, schema="dbo")


def downgrade() -> None:
    op.drop_index("ix_accruals_source", table_name="accruals", schema="dbo")
    op.drop_index(op.f("ix_accruals_month"), table_name="accruals", schema="dbo")
    op.drop_table("accruals", schema="dbo")
    op.drop_index(op.f("ix_goal_contributions_month"), table_name="goal_contributions", schema="dbo")
    op.drop_index(op.f("ix_goal_contributions_goal_id"), table_name="goal_contributions", schema="dbo")
    op.drop_table("goal_contributions", schema="dbo")
    op.drop_index(op.f("ix_billing_cycles_subscription_id"), table_name="billing_cycles", schema="dbo")
    op.drop_index(op.f("ix_billing_cycles_status"), table_name="billing_cycles", schema="dbo")
    op.drop_index(op.f("ix_billing_cycles_due_date"), table_name="billing_cycles", schema="dbo")
    op.drop_table("billing_cycles", schema="dbo")
    op.drop_index(op.f("ix_transactions_txn_date"), table_name="transactions", schema="dbo")
    op.drop_table("transactions", schema="dbo")
    op.drop_index(op.f("ix_subscription_prices_subscription_id"), table_name="subscription_prices", schema="dbo")
    op.drop_index("ix_subscription_prices_lookup", table_name="subscription_prices", schema="dbo")
    op.drop_table("subscription_prices", schema="dbo")
    op.drop_index(op.f("ix_subscriptions_status"), table_name="subscriptions", schema="dbo")
    op.drop_index(op.f("ix_subscriptions_name"), table_name="subscriptions", schema="dbo")
    op.drop_table("subscriptions", schema="dbo")
    op.drop_index(op.f("ix_plan_lines_plan_id"), table_name="plan_lines", schema="dbo")
    op.drop_table("plan_lines", schema="dbo")
    op.drop_index(op.f("ix_income_sources_name"), table_name="income_sources", schema="dbo")
    op.drop_table("income_sources", schema="dbo")
    op.drop_index(op.f("ix_envelopes_name"), table_name="envelopes", schema="dbo")
    op.drop_table("envelopes", schema="dbo")
    op.drop_index(op.f("ix_goals_name"), table_name="goals", schema="dbo")
    op.drop_table("goals", schema="dbo")
    op.drop_index(op.f("ix_expense_categories_name"), table_name="expense_categories", schema="dbo")
    op.drop_table("expense_categories", schema="dbo")
    op.drop_index(op.f("ix_allocation_plans_month"), table_name="allocation_plans", schema="dbo")
    op.drop_table("allocation_plans", schema="dbo")
    op.drop_index(op.f("ix_accounts_name"), table_name="accounts", schema="dbo")
    op.drop_table("accounts", schema="dbo")
