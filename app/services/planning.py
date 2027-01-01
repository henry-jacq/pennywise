"""Turn a hand-edited plan file into a checked monthly plan."""

from pathlib import Path

import yaml
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.money import to_rupees
from app.models import (
    Account,
    AccountType,
    AllocationPlan,
    AllocationPolicy,
    ExpenseCategory,
    Goal,
    IncomeCadence,
    IncomeSource,
    PlanLine,
    PlanStatus,
    PlanTargetType,
)
from app.schemas import AllocationPlanCreate, AllocationPlanLineCreate, PlanFile

TARGET_MODELS = {
    PlanTargetType.category: ExpenseCategory,
    PlanTargetType.goal: Goal,
    PlanTargetType.investment: Account,
}


def load_plan_file(path: Path) -> PlanFile:
    return PlanFile.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


def build_plan(session: Session, plan_file: PlanFile) -> AllocationPlanCreate:
    """Look up the names and income, then check that every rupee is allocated."""
    ids = _target_ids(session)
    lines = []
    for line in plan_file.lines:
        target_type, name = line.target
        if name not in ids[target_type]:
            raise ValueError(_unknown_name(target_type, name))
        lines.append(
            AllocationPlanLineCreate(
                target_type=target_type,
                target_id=ids[target_type][name],
                amount=to_rupees(line.amount),
            )
        )
    return AllocationPlanCreate(
        month=plan_file.month,
        allocatable_income=to_rupees(allocatable_income_paise(session)),
        reserve=to_rupees(plan_file.reserve),
        lines=lines,
    )


def find_plan(session: Session, month: str) -> AllocationPlan | None:
    return session.scalars(
        select(AllocationPlan).where(AllocationPlan.month == month)
    ).one_or_none()


def line_name(session: Session, line: PlanLine) -> str:
    return session.get_one(TARGET_MODELS[line.target_type], line.target_id).name


def save_plan(session: Session, plan: AllocationPlanCreate) -> None:
    """Store the plan for its month, replacing an earlier version unless it is closed."""
    existing = find_plan(session, plan.month)
    if existing and existing.status == PlanStatus.closed:
        raise ValueError(f"{plan.month} is closed")
    if existing:
        session.delete(existing)
        session.flush()  # the month is unique, so the old plan must go first
    session.add(
        AllocationPlan(
            month=plan.month,
            allocatable_income_paise=plan.allocatable_income,
            reserve_paise=plan.reserve,
            status=PlanStatus.active,
            lines=[
                PlanLine(
                    target_type=line.target_type,
                    target_id=line.target_id,
                    amount_paise=line.amount,
                )
                for line in plan.lines
            ],
        )
    )


def delete_plan(session: Session, month: str) -> None:
    plan = find_plan(session, month)
    if plan is None:
        raise ValueError(f"{month} has no saved plan")
    if plan.status == PlanStatus.closed:
        raise ValueError(f"{month} is closed")
    session.delete(plan)


def allocatable_income_paise(session: Session) -> int:
    """Active monthly income that must be planned. Flexible income is left out."""
    query = select(func.sum(IncomeSource.expected_amount_paise)).where(
        IncomeSource.is_active,
        IncomeSource.cadence == IncomeCadence.monthly,
        IncomeSource.allocation_policy == AllocationPolicy.allocated,
    )
    return int(session.scalar(query) or 0)


def _target_ids(session: Session) -> dict[PlanTargetType, dict[str, int]]:
    categories = session.scalars(select(ExpenseCategory).where(ExpenseCategory.is_active))
    goals = list(session.scalars(select(Goal).where(Goal.is_active)))
    # Money for a linked account counts for its goal, so only the goal can be planned.
    linked = {goal.account_id for goal in session.scalars(select(Goal))}
    brokers = session.scalars(
        select(Account).where(Account.is_active, Account.type == AccountType.broker)
    )
    return {
        PlanTargetType.category: {category.name: category.id for category in categories},
        PlanTargetType.goal: {goal.name: goal.id for goal in goals},
        PlanTargetType.investment: {a.name: a.id for a in brokers if a.id not in linked},
    }


def _unknown_name(target_type: PlanTargetType, name: str) -> str:
    message = f"unknown {target_type.value} {name!r}"
    if target_type == PlanTargetType.investment:
        message += ". If it is linked to a goal, write the goal instead"
    return message
