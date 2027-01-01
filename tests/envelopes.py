"""Files as Pennywise wrote them before the reserve existed, when savings were kept in envelopes."""

import json

from pydantic import BaseModel


def with_envelopes(data: BaseModel) -> dict[str, list[dict[str, object]]]:
    """An export in the old form. What the reserve held is in one envelope, called Repairs."""
    content = json.loads(data.model_dump_json())
    entries = content.pop("reserve_entries")
    category = content["expense_categories"][0]
    content["envelopes"] = [
        {
            "id": 1,
            "name": "Repairs",
            "category_id": category["id"],
            "monthly_contribution_paise": 0,
            "target_balance_paise": None,
            "current_balance_paise": sum(entry["amount_paise"] for entry in entries),
            "allow_negative": False,
            "is_active": True,
            "notes": None,
            "created_at": category["created_at"],
            "updated_at": category["updated_at"],
        }
    ]
    content["assignments"] = []
    for plan in content["allocation_plans"]:
        _plan_an_envelope(plan, content["plan_lines"])
    for transaction in content["transactions"]:
        transaction["envelope_id"] = None
    for contribution in content["goal_contributions"]:
        del contribution["reserve_entry_id"]
        contribution["assignment_id"] = None
    for subscription in content["subscriptions"]:
        del subscription["investment_id"]
    return content


def _plan_an_envelope(plan: dict[str, object], lines: list[dict[str, object]]) -> None:
    line = {
        "id": max((line["id"] for line in lines), default=0) + 1,
        "plan_id": plan["id"],
        "target_type": "envelope",
        "target_id": 1,
        "amount_paise": plan.pop("reserve_paise"),
        "note": None,
    }
    lines.append(line)
    plan |= {"flexible_income_paise": 0, "left_over_paise": None}
