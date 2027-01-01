import enum


class AccountType(str, enum.Enum):
    bank = "bank"
    cash = "cash"
    wallet = "wallet"
    broker = "broker"
    credit_card = "credit_card"


class IncomeKind(str, enum.Enum):
    salary = "salary"
    rent = "rent"
    interest = "interest"
    other = "other"


class IncomeCadence(str, enum.Enum):
    monthly = "monthly"
    quarterly = "quarterly"
    annual = "annual"
    irregular = "irregular"


class AllocationPolicy(str, enum.Enum):
    """`allocated` income must be planned to the rupee.

    `flexible` income is deliberately excluded from the
    zero-based constraint. Closing the month adds it to the reserve.
    """

    allocated = "allocated"
    flexible = "flexible"


class CategoryKind(str, enum.Enum):
    essential = "essential"
    discretionary = "discretionary"
    savings = "savings"
    investment = "investment"


class BillingIntervalUnit(str, enum.Enum):
    day = "day"
    week = "week"
    month = "month"
    year = "year"


class PaymentMode(str, enum.Enum):
    auto_debit = "auto_debit"
    manual_recharge = "manual_recharge"
    upi_mandate = "upi_mandate"
    card = "card"
    cash = "cash"


class SubscriptionStatus(str, enum.Enum):
    trial = "trial"
    active = "active"
    paused = "paused"
    cancelled = "cancelled"
    lapsed = "lapsed"


class LapseImpact(str, enum.Enum):
    """What breaks if you forget to pay. Drives reminder ranking."""

    none = "none"
    service_stops = "service_stops"
    penalty = "penalty"
    data_loss = "data_loss"


class PriceChangeReason(str, enum.Enum):
    initial = "initial"
    hike = "hike"
    promo = "promo"
    plan_change = "plan_change"
    discount_expiry = "discount_expiry"


class CycleStatus(str, enum.Enum):
    upcoming = "upcoming"
    due = "due"
    paid = "paid"
    skipped = "skipped"
    missed = "missed"
    refunded = "refunded"


class AccrualSourceType(str, enum.Enum):
    subscription = "subscription"
    one_off = "one_off"


class TxnDirection(str, enum.Enum):
    inflow = "inflow"
    outflow = "outflow"
    transfer = "transfer"


class PlanStatus(str, enum.Enum):
    draft = "draft"
    active = "active"
    closed = "closed"


class PlanTargetType(str, enum.Enum):
    category = "category"
    goal = "goal"
    investment = "investment"


class GoalKind(str, enum.Enum):
    emergency_fund = "emergency_fund"
    investment = "investment"
    purchase = "purchase"

