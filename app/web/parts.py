"""The parts every tab is made of. The sign shows more or less, the color shows good or bad."""

import pandas as pd
import streamlit as st

from app.core.money import format_inr
from app.reports.text import goal_eta, signed_change, signed_percent
from app.services.goals import GoalProgress
from app.services.trends import Change

# Good and bad, in the text colors Streamlit uses itself.
GREEN = {"light": "#0c5a44", "dark": "#7ed5b0"}
RED = {"light": "#9e303b", "dark": "#f2919a"}

type Table = list[dict[str, str]]


def show_metric(
    label: str, change: Change, compared_with: str, more_is_good: bool = True
) -> None:
    """A large amount, and how much more or less it is than before."""
    percent = signed_percent(change.now, change.before or 0)
    st.metric(
        label,
        format_inr(change.now),
        delta=percent or None,
        delta_color="normal" if more_is_good else "inverse",
        delta_description=f"from {compared_with}" if percent else None,
    )


def show_goal_bars(
    goals: list[GoalProgress], changes: dict[int, Change], when_empty: str
) -> None:
    if not goals:
        st.write(when_empty)
    for progress in goals:
        saved = format_inr(progress.saved)
        target = format_inr(progress.goal.target_amount_paise)
        st.progress(
            max(0, min(progress.percent, 100)),
            text=f"**{progress.goal.name}** {progress.percent}%: {saved} of {target}, "
            f"{goal_eta(progress)}. This month: {colored(changes[progress.goal.id])}",
        )


def show_table(
    rows: Table, when_empty: str, change: str = "Change", more_is_good: bool = True
) -> None:
    """Amounts are on the right. The column named by `change` is green or red."""
    if not rows:
        st.write(when_empty)
        return
    amounts = [name for name in rows[0] if any(is_amount(row[name]) for row in rows)]
    right = st.column_config.TextColumn(alignment="right")
    wide = st.column_config.TextColumn(width=270)
    data = pd.DataFrame(rows).style
    if change in rows[0]:
        data = data.map(lambda text: change_style(text, more_is_good), subset=[change])
    st.dataframe(
        data,
        hide_index=True,
        width="stretch",
        height="content",
        column_config={"Why": wide, "Note": wide} | {name: right for name in amounts},
    )


def is_amount(text: str) -> bool:
    return text.lstrip("+-").startswith("₹")


def change_style(text: str, more_is_good: bool) -> str:
    if not text.startswith(("+", "-")):
        return ""
    is_good = text.startswith("+") == more_is_good
    theme = "dark" if st.context.theme.type == "dark" else "light"
    return f"color: {(GREEN if is_good else RED)[theme]}"


def describe(change: Change) -> str:
    """Such as +₹120.00 (+12%). Empty when nothing is known about before."""
    if change.before is None:
        return ""
    if change.now == change.before:
        return "0%"
    return signed_change(change.now, change.before)


def colored(change: Change) -> str:
    """For text next to savings, where more is always good."""
    text = describe(change)
    if text.startswith("+"):
        return f":green[{text}]"
    if text.startswith("-"):
        return f":red[{text}]"
    return text
