"""Reports as HTML for email. Styles are inline because mail apps often drop style sheets."""

from datetime import date
from html import escape

from app.core.money import format_inr
from app.reports.text import (
    LAPSE_NOTES,
    Block,
    NextSteps,
    Row,
    Section,
    headline,
    insight_blocks,
    long_date,
    month_name,
    month_notes,
    month_sections,
    next_steps,
    total_due,
)
from app.services.alerts import Alert
from app.services.closing import MonthSummary
from app.services.insights import MonthInsights

TEXT, MUTED, WARNING, LINE = "#1f2937", "#6b7280", "#b42318", "#e5e7eb"
CELL = f"padding:10px 0 10px 8px;border-bottom:1px solid {LINE};text-align:right;white-space:nowrap"
NAME_CELL = f"padding:10px 0;border-bottom:1px solid {LINE};text-align:left"


def alert_html(alerts: list[Alert], today: date) -> str:
    title = "1 payment needs attention"
    if len(alerts) > 1:
        title = f"{len(alerts)} payments need attention"
    rows = "".join(_alert_row(alert, today) for alert in alerts) + _total_row(alerts)
    hint = _muted('After paying, record it with: pennywise subs pay "NAME"')
    return _page(title, _table(rows) + hint)


def month_html(month: str, summary: MonthSummary, insights: MonthInsights) -> str:
    result = escape(headline(insights.spent, insights.planned))
    body = f'<p style="margin:0 0 24px;font-size:15px">{result}</p>'
    body += "".join(_section(section) for section in month_sections(summary))
    body += "".join(_muted(note) for note in month_notes(summary))
    body += "".join(_block(block) for block in insight_blocks(insights))
    body += _steps(next_steps(insights))
    return _page(month_name(month), body)


def text_html(title: str, text: str) -> str:
    """Any other text, in a fixed-width font so its columns stay straight."""
    style = "margin:0;font:13px/1.6 monospace;white-space:pre-wrap"
    return _page(title, f'<pre style="{style}">{escape(text)}</pre>')


def _page(title: str, body: str) -> str:
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width"></head>'
        '<body style="margin:0;background:#ffffff">'
        '<div style="max-width:560px;margin:0 auto;padding:24px 16px;'
        f'font:14px/1.5 Arial,Helvetica,sans-serif;color:{TEXT}">'
        f'<div style="font-size:12px;color:{MUTED}">Pennywise report</div>'
        f'<h1 style="margin:2px 0 20px;font-size:22px;line-height:1.3">{escape(title)}</h1>'
        f"{body}</div></body></html>"
    )


def _table(rows: str) -> str:
    style = "width:100%;border-collapse:collapse;font-size:13px;margin-bottom:24px"
    return f'<table style="{style}">{rows}</table>'


def _section(section: Section) -> str:
    heading = f"{NAME_CELL};font-size:15px"
    columns = "".join(
        f'<th style="{CELL};font-weight:normal;color:{MUTED}">{escape(column)}</th>'
        for column in section.columns
    )
    title = f'<tr><th style="{heading}">{escape(section.title)}</th>{columns}</tr>'
    return _table(title + "".join(_amount_row(row) for row in section.rows))


def _block(block: Block) -> str:
    rows = f'<tr><th colspan="2" style="{NAME_CELL};font-size:15px">{escape(block.title)}</th></tr>'
    details_cell = f"{NAME_CELL};text-align:right;padding-left:12px"
    for name, details in block.lines:
        rows += (
            f'<tr><td style="{NAME_CELL}">{escape(name)}</td>'
            f'<td style="{details_cell}">{escape(details)}</td></tr>'
        )
    return f'<div style="margin-top:24px">{_table(rows)}</div>'


def _steps(next_steps: NextSteps) -> str:
    items = "".join(
        f'<li style="margin-bottom:12px">{escape(step.text)}<br>'
        f'<code style="font-size:12px;color:{MUTED}">{escape(step.command)}</code></li>'
        for step in next_steps.steps
    )
    return (
        '<div style="font-size:15px;font-weight:bold;margin-bottom:8px">Next steps</div>'
        f'<div style="font-size:13px;margin-bottom:12px">{escape(next_steps.intro)}</div>'
        f'<ol style="margin:0;padding-left:20px;font-size:13px">{items}</ol>'
    )


def _total_row(alerts: list[Alert]) -> str:
    amount = format_inr(total_due(alerts))
    style = "padding:12px 0;font-size:15px;font-weight:bold"
    return (
        f'<tr><td style="{style}">Total due</td>'
        f'<td style="{style};text-align:right;white-space:nowrap">{amount}</td></tr>'
    )


def _amount_row(row: Row) -> str:
    *others, last = [format_inr(paise) for paise in row.amounts]
    color = WARNING if row.is_overspent else TEXT
    cells = "".join(f'<td style="{CELL}">{amount}</td>' for amount in others)
    cells += f'<td style="{CELL};font-weight:bold;color:{color}">{last}</td>'
    return f'<tr><td style="{NAME_CELL}">{escape(row.name)}</td>{cells}</tr>'


def _alert_row(alert: Alert, today: date) -> str:
    color = WARNING if alert.cycle.due_date < today else MUTED
    consequence = LAPSE_NOTES[alert.subscription.lapse_impact]
    details = f'<div style="color:{color}">{_due(alert.cycle.due_date, today)}</div>'
    if consequence:
        note = f"{consequence.capitalize()} after {long_date(alert.last_safe_day)}"
        details += f'<div style="color:{MUTED}">{note}</div>'
    amount = format_inr(alert.cycle.expected_amount_paise)
    return (
        f'<tr><td style="{NAME_CELL}"><b style="font-size:15px">'
        f"{escape(alert.subscription.name)}</b>{details}</td>"
        f'<td style="{CELL};font-size:15px;font-weight:bold;vertical-align:top">{amount}</td></tr>'
    )


def _due(due: date, today: date) -> str:
    days = (due - today).days
    if days < 0:
        return f"Overdue since {long_date(due)}"
    if days == 0:
        return "Due today"
    if days == 1:
        return "Due tomorrow"
    return f"Due in {days} days, on {long_date(due)}"


def _muted(text: str) -> str:
    return f'<p style="margin:0 0 8px;font-size:13px;color:{MUTED}">{escape(text)}</p>'
