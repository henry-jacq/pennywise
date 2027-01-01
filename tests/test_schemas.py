import unittest
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ValidationError

from app.models import (
    Account,
    ExpenseCategory,
    Goal,
    IncomeSource,
    ReserveEntry,
    Subscription,
)
from app.schemas import (
    AccountCreate,
    AllocationPlanCreate,
    ExpenseCategoryCreate,
    GoalCreate,
    IncomeSourceCreate,
    PlanFile,
    ReserveCreate,
    SeedData,
    SubscriptionCreate,
    TransactionCreate,
)

ACCOUNT = {"name": "Example Bank"}
CATEGORY = {"name": "Entertainment", "kind": "discretionary"}
INCOME = {
    "name": "Example income",
    "kind": "other",
    "account": "Example Bank",
    "expected_amount": 1000,
}
RESERVE = {"amount": 500, "date": date(2029, 12, 31)}
SUBSCRIPTION = {
    "name": "Music streaming",
    "category": "Entertainment",
    "account": "Example Bank",
    "amount": 100,
    "coverage_months": 1,
    "anchor_date": date(2030, 1, 1),
    "payment_mode": "card",
}
GOAL = {"name": "New bicycle", "kind": "purchase", "target_amount": 1000}


class SchemaTestCase(unittest.TestCase):
    def assert_rejected(
        self, schema: type[BaseModel], data: dict[str, object], message: str
    ) -> None:
        with self.assertRaisesRegex(ValidationError, message):
            schema.model_validate(data)


class FieldTests(SchemaTestCase):
    def test_rupees_become_paise(self):
        self.assertEqual(AccountCreate(**ACCOUNT, opening_balance="100.50").opening_balance, 10050)
        self.assertEqual(SubscriptionCreate(**SUBSCRIPTION).amount, 10000)

    def test_opening_balance_can_be_negative(self):
        self.assertEqual(AccountCreate(**ACCOUNT, opening_balance=-100).opening_balance, -10000)

    def test_inexact_money_is_rejected(self):
        for amount in (100.5, True, "1.234", "abc", None):
            with self.subTest(amount=amount):
                data = SUBSCRIPTION | {"amount": amount}
                self.assert_rejected(SubscriptionCreate, data, "amount")

    def test_money_limits(self):
        self.assertEqual(SubscriptionCreate(**SUBSCRIPTION | {"amount": 0}).amount, 0)
        self.assert_rejected(SubscriptionCreate, SUBSCRIPTION | {"amount": -1}, "amount")
        self.assert_rejected(
            IncomeSourceCreate, INCOME | {"expected_amount": -1}, "expected_amount"
        )
        self.assert_rejected(
            GoalCreate, GOAL | {"monthly_contribution": -1}, "monthly_contribution"
        )
        for amount in (0, -1):
            self.assert_rejected(ReserveCreate, RESERVE | {"amount": amount}, "amount")
        self.assert_rejected(GoalCreate, GOAL | {"target_amount": 0}, "target_amount")

    def test_subscription_is_a_cost_or_an_investment(self):
        no_category = {key: value for key, value in SUBSCRIPTION.items() if key != "category"}
        plan = SubscriptionCreate(**no_category, investment="Fund")
        self.assertEqual((plan.category, plan.investment), (None, "Fund"))

        cases = [
            (no_category, "either a category or an investment"),
            (SUBSCRIPTION | {"investment": "Fund"}, "either a category or an investment"),
            (no_category | {"investment": "Example Bank"}, "from the investment itself"),
        ]
        for data, message in cases:
            with self.subTest(data=data):
                self.assert_rejected(SubscriptionCreate, data, message)

    def test_names_are_stripped(self):
        self.assertEqual(AccountCreate(name="  Example Bank ").name, "Example Bank")

    def test_name_length(self):
        AccountCreate(name="a" * 50)
        self.assert_rejected(AccountCreate, {"name": "a" * 51}, "name")
        self.assert_rejected(GoalCreate, GOAL | {"name": "a" * 81}, "name")
        self.assert_rejected(AccountCreate, {"name": "   "}, "name")

    def test_unknown_field_is_rejected(self):
        self.assert_rejected(AccountCreate, ACCOUNT | {"balance": 1}, "balance")

    def test_unknown_enum_value_is_rejected(self):
        self.assert_rejected(AccountCreate, ACCOUNT | {"type": "piggy_bank"}, "type")

    def test_coverage_months_can_be_fractional(self):
        subscription = SubscriptionCreate(**SUBSCRIPTION | {"coverage_months": 1.5})
        self.assertEqual(subscription.coverage_months, Decimal("1.5"))

    def test_subscription_limits(self):
        invalid = {
            "coverage_months": (0, -1, "1.234", 1000),
            "billing_interval_count": (0,),
            "grace_days": (-1,),
            "utilization": (0, 6),
        }
        for field, values in invalid.items():
            for value in values:
                with self.subTest(field=field, value=value):
                    self.assert_rejected(SubscriptionCreate, SUBSCRIPTION | {field: value}, field)

    def test_subscription_required_fields(self):
        for field in ("amount", "anchor_date", "payment_mode", "coverage_months"):
            with self.subTest(field=field):
                data = {key: value for key, value in SUBSCRIPTION.items() if key != field}
                self.assert_rejected(SubscriptionCreate, data, field)

    def test_defaults_match_the_database_models(self):
        pairs = [
            (AccountCreate, Account),
            (IncomeSourceCreate, IncomeSource),
            (ExpenseCategoryCreate, ExpenseCategory),
            (ReserveCreate, ReserveEntry),
            (SubscriptionCreate, Subscription),
            (GoalCreate, Goal),
        ]
        for schema, model in pairs:
            columns = model.__table__.columns
            for name, field in schema.model_fields.items():
                if field.is_required():
                    continue
                with self.subTest(schema=schema.__name__, field=name):
                    possible = (name, f"{name}_paise", f"{name}_id")
                    column = next(columns[key] for key in possible if key in columns)
                    expected = column.default.arg if column.default is not None else None
                    self.assertEqual(field.default, expected)


class SeedDataTests(SchemaTestCase):
    def setUp(self):
        self.data = {
            "accounts": [ACCOUNT],
            "income_sources": [INCOME],
            "categories": [CATEGORY],
            "subscriptions": [SUBSCRIPTION],
            "goals": [GOAL],
        }
        self.fund = {"name": "Fund", "type": "broker"}
        self.regular = {k: v for k, v in SUBSCRIPTION.items() if k != "category"} | {
            "investment": "Fund"
        }

    def test_complete_file(self):
        seed = SeedData.model_validate(self.data | {"reserve": RESERVE})
        self.assertEqual(seed.subscriptions[0].name, "Music streaming")
        self.assertEqual(seed.reserve.amount, 50_000)

    def test_empty_file(self):
        self.assertEqual(SeedData().accounts, [])
        self.assertIsNone(SeedData().reserve)

    def test_envelopes_are_explained(self):
        self.assert_rejected(SeedData, self.data | {"envelopes": []}, "replaced by one reserve")

    def test_duplicate_names_are_rejected(self):
        for section, items in self.data.items():
            with self.subTest(section=section):
                self.assert_rejected(
                    SeedData, self.data | {section: items * 2}, f"duplicate name in {section}"
                )

    def test_names_are_compared_after_stripping(self):
        accounts = [ACCOUNT, {"name": " Example Bank "}]
        self.assert_rejected(SeedData, {"accounts": accounts}, "duplicate name in accounts")

    def test_same_name_in_different_sections(self):
        SeedData(accounts=[{"name": "Travel"}], goals=[GOAL | {"name": "Travel"}])

    def test_undefined_references_are_rejected(self):
        cases = [
            ("income_sources", INCOME, "account"),
            ("subscriptions", SUBSCRIPTION, "account"),
            ("subscriptions", SUBSCRIPTION, "category"),
        ]
        for section, item, reference in cases:
            with self.subTest(section=section, reference=reference):
                data = self.data | {section: [item | {reference: "Missing"}]}
                self.assert_rejected(SeedData, data, f"undefined {reference} 'Missing'")

    def test_regular_investment_needs_an_account_of_a_broker(self):
        data = self.data | {"accounts": [ACCOUNT, self.fund], "subscriptions": [self.regular]}
        self.assertEqual(SeedData.model_validate(data).subscriptions[0].investment, "Fund")

        data["accounts"] = [ACCOUNT, self.fund | {"type": "wallet"}]
        self.assert_rejected(SeedData, data, "undefined investment 'Fund'")


class AllocationPlanTests(SchemaTestCase):
    def plan(self, income: int | str, *amounts: int | str) -> dict[str, object]:
        lines = [
            {"target_type": "category", "target_id": target_id, "amount": amount}
            for target_id, amount in enumerate(amounts, start=1)
        ]
        return {"month": "2030-01", "allocatable_income": income, "lines": lines}

    def test_exact_plan(self):
        plan = AllocationPlanCreate.model_validate(self.plan(1000, "600.50", "399.50"))
        self.assertEqual(plan.allocatable_income, 100000)

    def test_zero_income_needs_no_lines(self):
        AllocationPlanCreate.model_validate(self.plan(0))

    def test_gap_is_stated_exactly(self):
        cases = [
            (self.plan(1000, "999.99"), "leaves ₹0.01 unallocated"),
            (self.plan(1000, 2500), "over-allocated by ₹1,500.00"),
            (self.plan(1000, 900) | {"reserve": "99.99"}, "leaves ₹0.01 unallocated"),
            (self.plan(1000, 900) | {"reserve": 101}, "over-allocated by ₹1.00"),
        ]
        for data, message in cases:
            with self.subTest(message=message):
                self.assert_rejected(AllocationPlanCreate, data, message)

    def test_reserve_takes_what_no_line_needs(self):
        for amounts, reserve in (((600,), 400), ((), 1000)):
            with self.subTest(reserve=reserve):
                data = self.plan(1000, *amounts) | {"reserve": reserve}
                self.assertEqual(
                    AllocationPlanCreate.model_validate(data).reserve, reserve * 100
                )
        self.assert_rejected(
            AllocationPlanCreate, self.plan(1000, 1001) | {"reserve": -1}, "reserve"
        )

    def test_repeated_target_is_rejected(self):
        data = self.plan(200, 100)
        data["lines"] *= 2
        self.assert_rejected(AllocationPlanCreate, data, "only once")

    def test_same_id_with_different_target_types(self):
        data = self.plan(200, 100)
        data["lines"].append({"target_type": "goal", "target_id": 1, "amount": 100})
        AllocationPlanCreate.model_validate(data)

    def test_envelopes_are_explained(self):
        data = {"month": "2030-01", "lines": [{"envelope": "Repairs", "amount": 200}]}
        self.assert_rejected(PlanFile, data, "replaced by one reserve.* reserve: 2000")

    def test_invalid_months_are_rejected(self):
        for month in ("2030-13", "2030-00", "2030-1", "January"):
            with self.subTest(month=month):
                self.assert_rejected(AllocationPlanCreate, self.plan(0) | {"month": month}, "month")


class TransactionTests(SchemaTestCase):
    def setUp(self):
        self.data = {"amount": 100, "date": date(2030, 1, 1)}

    def test_exactly_one_target(self):
        names = [{}, {"category": "Gifts", "to_account": "Fund"}, {"envelope": "Repairs"}]
        for name in names:
            with self.subTest(name=name):
                self.assert_rejected(TransactionCreate, self.data | name, "exactly one|envelope")

    def test_reserve_pays_only_whole_expenses(self):
        entry = TransactionCreate(**self.data, category="Gifts", from_reserve=True)
        self.assertTrue(entry.from_reserve)

        cases = [
            {"income": "Example income"},
            {"to_account": "Fund"},
            {"category": "Gifts", "spread_months": 3},
        ]
        for names in cases:
            with self.subTest(names=names):
                data = self.data | names | {"from_reserve": True}
                self.assert_rejected(TransactionCreate, data, "only pays for a whole expense")


if __name__ == "__main__":
    unittest.main()
