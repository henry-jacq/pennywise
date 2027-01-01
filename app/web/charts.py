"""The graphs of the web page. Each has the exact amounts in its tooltip."""

from datetime import date

import altair as alt
import pandas as pd
import streamlit as st

from app.core.money import format_inr
from app.reports.text import long_date
from app.services.trends import MonthTotal

# Blue and orange stay apart for colour-blind readers, in both themes.
COLORS = {"light": ["#257de0", "#f47230"], "dark": ["#338ced", "#e76624"]}
ROUNDED = 4
# Height of one row, and how much of it the bar fills.
ROW, BAR = 32, 20


def month_chart(totals: list[MonthTotal]) -> alt.Chart:
    rows = [
        {"Month": total.month, "Type": kind, "Rupees": paise // 100, "Amount": format_inr(paise)}
        for total in totals
        for kind, paise in (("Received", total.received), ("Spent", total.spent))
    ]
    return (
        alt.Chart(pd.DataFrame(rows))
        .mark_bar(cornerRadiusEnd=ROUNDED)
        .encode(
            x=alt.X(
                "Month:N",
                title=None,
                axis=alt.Axis(labelAngle=0),
                scale=alt.Scale(paddingInner=0.65, paddingOuter=0.3),
            ),
            xOffset=alt.XOffset("Type:N", scale=alt.Scale(paddingInner=0.08)),
            y=alt.Y("Rupees:Q", title="Rupees"),
            color=alt.Color(
                "Type:N",
                title=None,
                scale=alt.Scale(range=_colors()),
                legend=alt.Legend(orient="top"),
            ),
            tooltip=["Month", "Type", "Amount"],
        )
    )


def category_chart(rows: list[tuple[str, int]]) -> alt.Chart:
    """Bars in the given order, each with its amount at the end."""
    data = pd.DataFrame(
        {"Category": name, "Rupees": paise // 100, "Amount": format_inr(paise)}
        for name, paise in rows
    )
    bars = alt.Chart(data).encode(
        x=alt.X("Rupees:Q", axis=None),
        y=alt.Y("Category:N", title=None, sort=None, axis=alt.Axis(labelLimit=200)),
        tooltip=["Category", "Amount"],
    )
    columns = bars.mark_bar(size=BAR, cornerRadiusEnd=ROUNDED, color=_colors()[0])
    amounts = bars.mark_text(align="left", dx=6, color="gray").encode(text="Amount")
    return (columns + amounts).properties(height=alt.Step(ROW))


def reserve_chart(held: dict[date, int]) -> alt.LayerChart:
    """What the reserve held over time. It stays level until the next day it changes."""
    data = pd.DataFrame(
        {
            "Day": pd.Timestamp(day),
            "Rupees": paise // 100,
            "Date": long_date(day),
            "Amount": format_inr(paise),
        }
        for day, paise in held.items()
    )
    # Only days it changed have a label, so a short history does not repeat the same date.
    days = [alt.DateTime(year=day.year, month=day.month, date=day.day) for day in held]
    axis = alt.Axis(values=days, format="%-d %b %Y", grid=False, labelOverlap="greedy")
    chart = alt.Chart(data).encode(
        x=alt.X("Day:T", title=None, axis=axis), y=alt.Y("Rupees:Q", title="Rupees")
    )
    color = _colors()[0]
    area = chart.mark_area(interpolate="step-after", color=color, opacity=0.12)
    line = chart.mark_line(interpolate="step-after", color=color, strokeWidth=2)
    points = chart.mark_circle(color=color, size=70, opacity=1).encode(tooltip=["Date", "Amount"])
    return area + line + points


def _colors() -> list[str]:
    return COLORS["dark" if st.context.theme.type == "dark" else "light"]
