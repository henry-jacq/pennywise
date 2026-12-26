# Pennywise - Finance Tracker

A Personal Finance Knowledge Base

## Changelog

- **2026-12-26:** Added `tx add` to record transactions. `subs pay` now records one too.
- **2026-12-26:** Moved the code into `app/`, with commands in `app/commands/`.
- **2026-12-26:** Added `plan validate` to check a monthly plan.
- **2026-12-26:** Added `subs pay` to mark payments as paid.
- **2026-12-26:** Added the `subs upcoming`, `subs calendar` and `subs accrual` commands.
- **2026-12-26:** Added setup steps and the `db init`, `db seed` and `subs list` commands.

## Notes

amortize_over_months - not fitted into single month expense

Need graph visualizer

need tags 

sinking funds

## Setup

Needs Python 3.14 and an existing, empty PostgreSQL database.

1. Create a `.env` file with your own values:

   ```
   DATABASE_URL=postgresql+psycopg://USER:PASSWORD@localhost:5432/DATABASE
   ```

2. Install, create the tables and load the example data:

   ```bash
   python -m venv .venv
   source .venv/bin/activate
   pip install -e .
   pennywise db init
   pennywise db seed seed.example.toml
   pennywise subs list
   ```

`db seed` can be run again safely: it adds new rows and leaves existing ones alone.

## Commands

| Command | What it does |
|---|---|
| `pennywise subs list` | The monthly cost of each active subscription |
| `pennywise subs upcoming --days 60` | Payments due soon or overdue |
| `pennywise subs pay "Magazine"` | Marks the oldest unpaid payment as paid and records the transaction. Options: `--amount 1300`, `--on 2027-01-05` |
| `pennywise subs calendar 2027` | Cash needed each month, with expensive months flagged |
| `pennywise subs accrual 2027` | Cost of each month, with payments spread over what they cover |
| `pennywise tx add 250 --category Household` | Records spending. Use `--envelope`, `--income` or `--to` instead for other movements |
| `pennywise plan validate plan.example.yaml` | Checks that a plan uses exactly the month's income, or shows the gap |

A late payment starts a new period on the day you paid, so later due dates move with it. An early
payment keeps them as they were.

If spending may be a subscription payment, `tx add` asks before linking the two.

The `subs` commands, except `subs list`, also plan payments 18 months ahead and save that plan.

## Development

| Path | Holds |
|---|---|
| `main.py` | Entry point; connects the command groups |
| `app/commands/` | One file per command group: input, output and nothing else |
| `app/services/` | The logic: billing, planning, seeding, transactions |
| `app/core/` | What everything else builds on: config, database, money |
| `app/schemas.py` | Checks for seed and plan files |
| `app/models/` | Database tables |

Run the tests with `python -m unittest`. The database tests are skipped unless `TEST_DATABASE_URL`
points to an empty, disposable database.

After changing a model, create a migration with
`alembic revision --autogenerate -m "what changed"`, then run `pennywise db init`.

Keep real figures in a separate file that is never committed.

## Features:

- Prepaid expense amortizer: Requires amount, months to amortize
- Allocation validator: validate the allocations sum to total income
- Flexible pool: untagged incomes lands here, not precommited assigned at month-end
- Goal Tracker: Emergency Fund Target, other contributions
- Monthly close: reconciles the planned vs actual, rolls over leftover and print one screen summary
